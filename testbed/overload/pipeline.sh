#!/bin/bash
set -e
cd "$(dirname "$0")"
export MSYS_NO_PATHCONV=1
V="$(pwd -W 2>/dev/null || pwd):/w"
docker wait cnt0 cnt1 cnt2 cnt3 cnt4 cnt5 >/dev/null
for i in 0 1 2 3 4 5; do docker logs cnt$i > data/log_cnt$i.txt 2>&1; done
t=$(cat data/test_*.jsonl | wc -l); r=$(cat data/rand_*.jsonl | wc -l); o=$(cat data/obs_*.jsonl | wc -l)
echo "collected test=$t rand=$r obs=$o"
[ $t -ge 1000 ] && [ $r -ge 1140 ] && [ $o -ge 1140 ]
docker run --rm -v "$V" cnt-analysis python3 train.py
for w in 0 1 2 3 4 5; do docker run -d --name live$w --privileged -v "$V" cnt-analysis python3 live.py $w 6 150 >/dev/null; done
docker wait live0 live1 live2 live3 live4 live5 >/dev/null
for i in 0 1 2 3 4 5; do docker logs live$i > data/log_live$i.txt 2>&1; done
echo "live=$(cat data/live_*.jsonl | wc -l) errors=$(cat data/log_*.txt | grep -c ERR || true)"
docker run --rm -v "$V" cnt-analysis python3 analyze.py > results_analysis.log 2>&1
echo ANALYSIS_DONE; ls results
