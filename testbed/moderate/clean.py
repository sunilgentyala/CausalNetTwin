"""Drop episodes that overlapped a host suspension or recorded no requests. test/live: whole context. usage: clean.py MODE..."""
import json, glob, sys
for mode in sys.argv[1:]:
    files = sorted(glob.glob(f"data/{mode}_*.jsonl")); data = {f: [json.loads(l) for l in open(f) if l.endswith(chr(10))] for f in files}
    T = sorted(r["t"] for v in data.values() for r in v); gaps = [(a, b) for a, b in zip(T, T[1:]) if b - a > 60]
    bad = []
    for v in data.values():
        for a, b in gaps:
            later = [r for r in v if r["t"] >= b]
            if later and later[0]["t"] - b < 60: bad.append(later[0])
        bad += [r for r in v if r["outcome"]["n_rpc"] == 0]
    ctx = mode in ("test", "live")
    key = (lambda r: r["ctx"]["seed"]) if ctx else (lambda r: (r["ctx"]["seed"], r["arm"]))
    K = {key(r) for r in bad}; n = 0
    for f, v in data.items():
        keep = [r for r in v if key(r) not in K]; n += len(v) - len(keep)
        if len(keep) != len(v):
            with open(f"data/removed_{mode}.jsonl", "a") as out:
                for r in v:
                    if key(r) in K: out.write(json.dumps(r) + chr(10))
        open(f, "w", newline=chr(10)).write("".join(json.dumps(r) + chr(10) for r in keep))
    print(mode, "gaps", len(gaps), "removed", n)
