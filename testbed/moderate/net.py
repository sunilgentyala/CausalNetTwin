"""Leaf-spine emulation with Linux namespaces, htb shaping and RED/ECN queues."""
import json, random, subprocess as sp, threading, time, sys, os
import numpy as np

def sh(c, check=True):
    r = sp.run(c, shell=True, capture_output=True, text=True)
    if check and r.returncode: raise RuntimeError(c + " :: " + r.stderr)
    return r.stdout

def ns(n, c, check=True): return sh(f"ip netns exec {n} {c}", check)

T = 4  # tenants: 0 rpc, 1 ai, 2 storage, 3 shuffle
SCEN = ["mixed", "allreduce", "oversub", "degraded_link", "elephant", "collision"]
ACTIONS = ["noop", "reroute", "ecn_low", "ecn_high", "limit_bulk", "prio_rpc"]
RPC_SHARE, PRIO_SHARE = 0.25, 0.5  # guaranteed uplink share of the latency-sensitive class
ECN = {"default": (30000, 90000), "low": (12000, 36000), "high": (75000, 225000)}
PRE, OBS, SETTLE, POST = 1.5, 2.0, 0.3, 3.0

def veth(a, an, b, bn):
    sh(f"ip -n {a} link add {an} type veth peer name {bn} netns {b}")
    for n, d in ((a, an), (b, bn)):
        sh(f"ip -n {n} link set {d} up")
        ns(n, f"ethtool -K {d} tso off gso off gro off", False)

def build():
    names = ["leaf1", "leaf2", "sp0", "sp1"] + [f"h{i}" for i in range(T)] + [f"r{i}" for i in range(T)]
    for n in names:
        sh(f"ip netns add {n}"); sh(f"ip -n {n} link set lo up")
        ns(n, "sysctl -qw net.ipv4.ip_forward=1 net.ipv4.tcp_ecn=1 net.ipv4.conf.all.rp_filter=0 net.ipv4.conf.default.rp_filter=0")
        ns(n, "sysctl -qw net.ipv4.tcp_no_metrics_save=1", False)
    for i in range(T):
        for host, leaf, net in ((f"h{i}", "leaf1", f"10.1.{i}"), (f"r{i}", "leaf2", f"10.2.{i}")):
            veth(host, "eth0", leaf, f"to_{host}")
            sh(f"ip -n {host} addr add {net}.2/24 dev eth0"); sh(f"ip -n {leaf} addr add {net}.1/24 dev to_{host}")
            sh(f"ip -n {host} route add default via {net}.1 congctl dctcp")
        ns(f"r{i}", "tc qdisc add dev eth0 root netem delay 200us limit 10000")
    for s in range(2):
        veth("leaf1", f"up{s}", f"sp{s}", "d1"); veth("leaf2", f"up{s}", f"sp{s}", "d2")
        sh(f"ip -n leaf1 addr add 10.3.{s}.1/24 dev up{s}"); sh(f"ip -n sp{s} addr add 10.3.{s}.2/24 dev d1")
        sh(f"ip -n leaf2 addr add 10.4.{s}.1/24 dev up{s}"); sh(f"ip -n sp{s} addr add 10.4.{s}.2/24 dev d2")
        sh(f"ip -n sp{s} route add 10.1.0.0/16 via 10.3.{s}.1"); sh(f"ip -n sp{s} route add 10.2.0.0/16 via 10.4.{s}.1")
    for i in range(T):
        sh(f"ip -n leaf1 rule add from 10.1.{i}.2 table {100+i} pref {100+i}")
        sh(f"ip -n leaf2 rule add from 10.2.{i}.2 table {100+i} pref {100+i}")
    servers = []
    for i in range(T):
        servers.append(sp.Popen(["ip", "netns", "exec", f"r{i}", "python3", "/w/traffic.py", "server", "5000"]))
    time.sleep(1.0)
    return servers

def route(t, s):
    sh(f"ip -n leaf1 route replace 10.2.0.0/16 via 10.3.{s}.2 table {100+t}")
    sh(f"ip -n leaf2 route replace 10.1.0.0/16 via 10.4.{s}.2 table {100+t}")

def red(dev, parent, handle, cap, ecn, verb):
    lo, hi = ECN[ecn]
    ns("leaf1", f"tc qdisc {verb} dev {dev} parent {parent} handle {handle}: red limit 450000 min {lo} max {hi} "
                f"avpkt 1500 burst {(2*lo+hi)//(3*1500)+1} bandwidth {cap}mbit probability 1.0 ecn")

def uplink(s, cap):
    d = f"up{s}"
    ns("leaf1", f"tc qdisc del dev {d} root", False)
    ns("leaf1", f"tc qdisc add dev {d} root handle 1: htb default 20")
    ns("leaf1", f"tc class add dev {d} parent 1: classid 1:1 htb rate {cap}mbit ceil {cap}mbit quantum 3000")
    for c, share in ((10, RPC_SHARE), (20, 1 - RPC_SHARE)):
        ns("leaf1", f"tc class add dev {d} parent 1:1 classid 1:{c} htb rate {cap*share:.1f}mbit ceil {cap}mbit prio 1 quantum 3000")
    red(d, "1:10", 10, cap, "default", "add"); red(d, "1:20", 20, cap, "default", "add")
    ns("leaf1", f"tc filter add dev {d} parent 1: protocol ip u32 match ip src 10.1.0.2/32 flowid 1:10")

def set_cap(s, cap):
    d = f"up{s}"
    ns("leaf1", f"tc class change dev {d} parent 1: classid 1:1 htb rate {cap}mbit ceil {cap}mbit quantum 3000")
    for c, share in ((10, RPC_SHARE), (20, 1 - RPC_SHARE)):
        ns("leaf1", f"tc class change dev {d} parent 1:1 classid 1:{c} htb rate {cap*share:.1f}mbit ceil {cap}mbit prio 1 quantum 3000")

def host_rate(t, mbit):
    ns(f"h{t}", "tc qdisc del dev eth0 root", False)
    ns(f"h{t}", "tc qdisc add dev eth0 root handle 1: htb default 1")
    ns(f"h{t}", f"tc class add dev eth0 parent 1: classid 1:1 htb rate {mbit}mbit ceil {mbit}mbit quantum 3000")
    ns(f"h{t}", "tc qdisc add dev eth0 parent 1:1 handle 10: fq_codel ecn limit 2000", False)

def context(seed, scen):
    r = random.Random(seed * 7919 + 17)
    c = {"seed": seed, "scen": scen,
         "cap": r.choice([40, 50, 60]), "place": [r.randrange(2) for _ in range(T)],
         "rpc_rate": r.uniform(35, 60), "ai_flows": r.randint(2, 4), "ai_size": r.randint(100, 220) * 1000,
         "ai_period": r.uniform(0.5, 0.9), "st_n": r.randint(1, 2), "shf_rate": r.uniform(2, 7),
         "extra_n": 0, "bad": -1, "bad_cap": 0, "ev": r.uniform(0.5, 1.9)}
    if scen == "allreduce": c.update(ai_flows=r.randint(4, 7), ai_period=r.uniform(0.4, 0.7))
    if scen == "oversub": c.update(cap=r.choice([30, 35, 40]), st_n=r.randint(2, 3))
    if scen == "degraded_link": c.update(bad=r.randrange(2), bad_cap=r.choice([15, 20, 25]))
    if scen == "elephant": c.update(extra_n=r.randint(2, 4))
    if scen == "collision": c.update(st_n=r.randint(3, 4), ai_flows=r.randint(4, 6), shf_rate=r.uniform(5, 10))
    return c

def qstats():
    out = {}
    for s in range(2):
        q = json.loads(ns("leaf1", f"tc -s -j qdisc show dev up{s}"))
        reds = [x for x in q if x["kind"] == "red"]
        out[s] = {"bytes": sum(x["bytes"] for x in reds), "pk": sum(x["packets"] for x in reds),
                  "drop": sum(x["drops"] for x in reds), "mark": sum(x.get("marked", x.get("options", {}).get("marked", 0)) for x in reds),
                  "backlog": sum(x.get("backlog", 0) for x in reds)}
    return out

def marks():
    tot = {}
    for s in range(2):
        txt = ns("leaf1", f"tc -s qdisc show dev up{s}")
        tot[s] = sum(int(l.split()[1]) for l in txt.splitlines() if l.strip().startswith("marked"))
    return tot

def hostbytes():
    return [json.loads(sh(f"ip -n h{i} -s -j link show eth0"))[0]["stats64"]["tx"]["bytes"] for i in range(T)]

class Sampler(threading.Thread):
    def __init__(s): super().__init__(daemon=True); s.rows = []; s.stop = False
    def run(s):
        while not s.stop:
            t = time.monotonic(); q = qstats()
            s.rows.append((t, q[0]["backlog"], q[1]["backlog"])); time.sleep(0.1)

def window(t0, t1, q0, q1, m0, m1, h0, h1, rows, ctx):
    dt = t1 - t0; f = {}
    for s in range(2):
        pk = max(q1[s]["pk"] - q0[s]["pk"], 1); d = max(q1[s]["drop"] - q0[s]["drop"], 0)
        b = [r[1 + s] for r in rows if t0 <= r[0] <= t1] or [0]
        f[f"mbps{s}"] = (q1[s]["bytes"] - q0[s]["bytes"]) * 8 / dt / 1e6
        f[f"loss{s}"] = 100 * d / (pk + d); f[f"mark{s}"] = max(m1[s] - m0[s], 0) / pk
        f[f"q{s}"] = float(np.mean(b)); f[f"qmax{s}"] = float(np.max(b))
    for t in range(T): f[f"ten{t}"] = (h1[t] - h0[t]) * 8 / dt / 1e6
    return f

def rpc_stats(log, t0, t1, slo=0.030):
    d = np.array([x[2] - x[1] for x in log if x[0] == "rpc" and t0 <= x[1] < t1])
    ok = np.array([x[4] for x in log if x[0] == "rpc" and t0 <= x[1] < t1])
    if not len(d): return {"n_rpc": 0, "p50": np.nan, "p95": np.nan, "p99": np.nan, "slo": np.nan}
    d = np.where(ok == 1, d, np.maximum(d, 1.0)) * 1000
    return {"n_rpc": len(d), "p50": float(np.percentile(d, 50)), "p95": float(np.percentile(d, 95)),
            "p99": float(np.percentile(d, 99)), "slo": float(100 * np.mean(d > slo * 1000))}

def ai_stats(log, t0, t1):
    g = {}
    for x in log:
        if x[0].startswith("ai"): g.setdefault(x[0], []).append(x)
    v = [(max(y[2] for y in l) - min(y[1] for y in l)) * 1000 for l in g.values() if t0 <= min(y[1] for y in l) < t1]
    return float(np.mean(v)) if v else np.nan

def apply(action, ctx, place, obs):
    """Install one remediation. Returns an undo function."""
    cap = ctx["cap"]
    if action == "reroute":
        hot = max((0, 1), key=lambda s: obs[f"q{s}"] + 1000 * obs[f"loss{s}"] + obs[f"mbps{s}"])
        cands = [t for t in (1, 2, 3) if place[t] == hot]
        if not cands: return lambda: None
        t = max(cands, key=lambda t: obs[f"ten{t}"]); route(t, 1 - hot); return lambda: route(t, hot)
    if action in ("ecn_low", "ecn_high"):
        def setecn(level):
            for s in range(2):
                c = ctx["bad_cap"] if s == ctx["bad"] else cap
                red(f"up{s}", "1:10", 10, c, level, "change"); red(f"up{s}", "1:20", 20, c, level, "change")
        setecn(action.split("_")[1]); return lambda: setecn("default")
    if action == "limit_bulk":
        t = max((2, 3), key=lambda t: obs[f"ten{t}"])
        lim = max(4, round(cap * 0.25))
        ns(f"h{t}", f"tc class change dev eth0 parent 1: classid 1:1 htb rate {lim}mbit ceil {lim}mbit quantum 3000")
        return lambda: ns(f"h{t}", "tc class change dev eth0 parent 1: classid 1:1 htb rate 100mbit ceil 100mbit quantum 3000")
    if action == "prio_rpc":
        def pr(on):
            for s in range(2):
                c = ctx["bad_cap"] if s == ctx["bad"] else cap
                ns("leaf1", f"tc class change dev up{s} parent 1:1 classid 1:10 htb rate {c*(PRIO_SHARE if on else RPC_SHARE):.1f}mbit ceil {c}mbit prio {0 if on else 1} quantum 3000")
        pr(True); return lambda: pr(False)
    return lambda: None

def live(tag):
    return [json.loads(l) for l in open(f"/tmp/{tag}_0.json.live") if l.endswith(chr(10))]

def episode(ctx, decide, verify=None, tag="x"):
    """Run one episode. decide(features)->action. verify(pre, early)->bool requests rollback."""
    place = list(ctx["place"])
    for s in range(2): uplink(s, ctx["cap"])
    for t in range(T): host_rate(t, 100); route(t, place[t])
    start = time.monotonic() + 0.5
    total = PRE + OBS + SETTLE + POST
    end = start + total + 0.8
    obs0 = start + PRE; obs1 = obs0 + OBS; p0 = obs1 + SETTLE; p1 = p0 + POST
    specs = [dict(kind="rpc", size=20000, rate=ctx["rpc_rate"]),
             dict(kind="ai", size=ctx["ai_size"], flows=ctx["ai_flows"], period=ctx["ai_period"]),
             dict(kind="storage", size=1500000, n=ctx["st_n"], extra_n=ctx["extra_n"], extra_at=obs0 + ctx["ev"]),
             dict(kind="shuffle", size=250000, rate=ctx["shf_rate"])]
    procs = []
    for i, s in enumerate(specs):
        s.update(seed=ctx["seed"] * 10 + i, start=start, end=end, dst=f"10.2.{i}.2", port=5000, out=f"/tmp/{tag}_{i}.json")
        procs.append(sp.Popen(["ip", "netns", "exec", f"h{i}", "python3", "/w/traffic.py", "client", json.dumps(s)]))
    smp = Sampler(); smp.start()
    if ctx["bad"] >= 0:
        threading.Timer(max(0, obs0 + ctx["ev"] - time.monotonic()), set_cap, (ctx["bad"], ctx["bad_cap"])).start()
    def snap(at):
        time.sleep(max(0, at - time.monotonic())); return time.monotonic(), qstats(), marks(), hostbytes()
    a = snap(obs0); mid = snap(obs0 + OBS / 2); b = snap(obs1)
    def win(x, y): return window(x[0], y[0], x[1], y[1], x[2], y[2], x[3], y[3], smp.rows, ctx)
    pre = win(a, b); late = win(mid, b)
    feats = dict(pre)
    feats.update({"d_" + k: late[k] - pre[k] for k in pre})
    feats.update({f"place{t}": place[t] for t in range(T)})
    feats["cap"] = ctx["cap"]
    lv = live(tag)
    pr = rpc_stats(lv, obs0, obs1)
    feats.update({"pre_" + k: pr[k] for k in ("p50", "p95", "p99", "slo")})
    action = decide(feats)
    t_act = time.monotonic()
    if ctx.get('delay'):  # stress test: the chosen action reaches the switch late
        threading.Timer(SETTLE + ctx['delay'], apply, (action, ctx, place, pre)).start(); undo = lambda: None
    else:
        undo = apply(action, ctx, place, pre)
    install_ms = (time.monotonic() - t_act) * 1000
    c = snap(max(p0, time.monotonic()))
    rolled = False; undo_ms = np.nan
    if verify is not None and action != "noop":
        e = snap(c[0] + 0.8)
        if verify(feats, action, dict(win(c, e), **rpc_stats(live(tag), c[0], e[0] - 0.1))):
            t_u = time.monotonic(); undo(); undo_ms = (time.monotonic() - t_u) * 1000; rolled = True
    d = snap(p1)
    post = win(c, d)
    for p in procs: p.wait(timeout=30)
    smp.stop = True; smp.join()
    log = []
    for i in range(T):
        log += json.load(open(f"/tmp/{tag}_{i}.json"))
    o = rpc_stats(log, c[0], p1)
    o["ai_ms"] = ai_stats(log, c[0], p1)
    o["loss"] = (post["loss0"] + post["loss1"]) / 2
    bulk = np.array([post[f"ten{t}"] for t in (1, 2, 3)])
    o["jain"] = float(bulk.sum() ** 2 / (3 * (bulk ** 2).sum() + 1e-9))
    o["goodput"] = float(bulk.sum() + post["ten0"])
    return {"features": feats, "action": action, "outcome": o, "rolled_back": rolled,
            "install_ms": install_ms, "undo_ms": undo_ms, "load1": os.getloadavg()[0]}
