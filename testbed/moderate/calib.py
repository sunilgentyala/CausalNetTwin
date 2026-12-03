"""No-action runs on separate contexts, used only to set the offered load. usage: calib.py WORKER NWORKERS COUNT"""
import json, sys
import net
w, n, count = map(int, sys.argv[1:4]); srv = net.build()
with open(f"/w/calib/noop_{w}.jsonl", "w") as out:
    for i in range(w, count, n):
        ctx = net.context(500000 + i, net.SCEN[i % 6])
        res = net.episode(ctx, lambda f: "noop", tag=f"cal{w}"); res.update(ctx=ctx)
        out.write(json.dumps(res) + chr(10)); out.flush()
for s in srv: s.kill()
