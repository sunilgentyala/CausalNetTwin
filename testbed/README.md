# Measured emulation testbed

Linux network namespaces form a leaf-spine fabric inside a privileged Docker container. Traffic is real Data Center TCP shaped by HTB with RED/ECN queues. Every number below is computed from the logged episodes in this folder. This replaces the earlier parameter-driven simulator as the source of any performance statement.

## Contents

| Path | Description |
|---|---|
| `overload/` | Configuration A: heavily loaded fabric. 4800 episodes. |
| `moderate/` | Configuration B: lighter load with a larger request share, defined after A had been analyzed. 4800 episodes. |
| `*/data/` | Episode logs (JSON lines): `test` (every action replayed on 150 held-out contexts), `rand` (randomized interventions), `obs` (rule-based logs), `live` (closed loop). |
| `*/results/` | Computed tables and figures. |
| `moderate/calib/` | No-action runs used only to set the offered load of configuration B. |
| `static.py`, `static_paired.py` | Fixed single-action baselines and paired comparisons (output: `moderate/results/static.json`). |

## Results on 150 held-out contexts

P99 request completion time is the geometric mean ratio to no action (lower is better). Harm is the share of contexts made worse than no action.

| Policy | Overload P99 ratio | Overload harm | Moderate P99 ratio | Moderate harm |
|---|---|---|---|---|
| No action | 1.000 | 0.0% | 1.000 | 0.0% |
| Threshold runbook | 1.131 | 38.0% | 0.691 | 8.7% |
| Model fitted to rule-based logs | 0.918 | 12.0% | 0.295 | 0.0% |
| Randomized model, greedy | 0.645 | 23.3% | 0.292 | 0.7% |
| Randomized model with safety gate | 0.676 | 12.0% | 0.292 | 0.7% |
| Best single fixed action, chosen in hindsight (reroute / prioritize requests) | 0.845 | 34.7% | 0.295 | 0.7% |
| Best measured safe action (not achievable online) | 0.599 | 0.0% | 0.260 | 0.0% |

## How to read this

- Under overload the gated model had a lower P99 ratio than the best fixed action, but the paired difference is not statistically significant (ratio 0.80, 95% interval 0.61 to 1.04, p = 0.12). It did cause harm far less often.
- At moderate load, always prioritizing requests matched the learned controller (ratio 0.989, p = 0.29). Learning added no practical benefit there.
- The best fixed action is picked after seeing the test results, which favors that baseline.

## Limitations

Emulation on one host with link rates scaled to tens of megabits per second; DCTCP rather than RDMA; synthetic workloads; single decisions per context; no comparison with reinforcement learning controllers. Episodes interrupted by a host suspension, or with no recorded requests, were discarded and rerun.

## Reproduce the analysis from the logged episodes

```bash
cd testbed
docker build -t cnt-analysis -f overload/Dockerfile overload
docker build -t cnt-testbed -f overload/Dockerfile.testbed overload
for c in overload moderate; do
  docker run --rm -v "$PWD/$c:/w" cnt-analysis sh -c "python3 train.py && python3 analyze.py && python3 extra.py"
done
docker run --rm -v "$PWD:/w" -w /w cnt-analysis sh -c "python3 static.py && python3 static_paired.py"
```

Collecting new episodes needs privileged containers; see `run_worker.sh` and `pipeline.sh` in each configuration. New timing measurements depend on the host and will differ from the logged ones.
