import json, glob, numpy as np, collections
from collect import operator
R=[json.loads(l) for f in glob.glob("calib/noop_*.jsonl") for l in open(f)]
p=np.array([r["outcome"]["p99"] for r in R]); print("n",len(R),"p99 pct10/25/50/75/90",np.percentile(p,[10,25,50,75,90]).round(0),"<30ms",round(100*(p<30).mean()),"<1s",round(100*(p<1000).mean()),"loss",round(np.mean([r["outcome"]["loss"] for r in R]),2),"load med",np.median([r["load1"] for r in R]))
for sc in ["mixed","allreduce","oversub","degraded_link","elephant","collision"]:
    q=[r["outcome"]["p99"] for r in R if r["ctx"]["scen"]==sc]; print(sc, round(np.median(q)), sum(x<1000 for x in q),"/",len(q))
class N:
    def random(s): return 1.0
print("runbook (no exploration):", collections.Counter(operator(dict(r["features"], pre_p99=r["features"].get("pre_p99") or 1000), N()) for r in R))
