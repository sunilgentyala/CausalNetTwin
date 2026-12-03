#!/bin/bash
# idempotent: rerun after any interruption
cd "$(dirname "$0")"; export MSYS_NO_PATHCONV=1; V="$(pwd -W 2>/dev/null || pwd):/w"
collect() {
  for w in 0 1 2 3 4 5 6 7; do
    if [ "$(docker inspect -f '{{.State.Running}}' col$w 2>/dev/null)" != "true" ]; then
      docker rm -f col$w >/dev/null 2>&1; docker run -d --name col$w --privileged -e W=$w -e NW=8 -v "$V" cnt-testbed sh run_worker.sh >/dev/null; fi
  done
  docker wait col0 col1 col2 col3 col4 col5 col6 col7 >/dev/null
  for w in 0 1 2 3 4 5 6 7; do docker logs col$w > data/log_col$w.txt 2>&1; docker rm col$w >/dev/null; done
}
live() {
  for w in 0 1 2 3 4 5; do
    if [ "$(docker inspect -f '{{.State.Running}}' lv$w 2>/dev/null)" != "true" ]; then
      docker rm -f lv$w >/dev/null 2>&1; docker run -d --name lv$w --privileged -v "$V" cnt-analysis python3 live.py $w 6 150 >/dev/null; fi
  done
  docker wait lv0 lv1 lv2 lv3 lv4 lv5 >/dev/null
  for w in 0 1 2 3 4 5; do docker logs lv$w > data/log_live$w.txt 2>&1; docker rm lv$w >/dev/null; done
}
n() { cat data/$1_*.jsonl 2>/dev/null | wc -l; }
if [ ! -f data/.collected ]; then
  collect; python clean.py test rand obs; collect
  echo "collected test=$(n test) rand=$(n rand) obs=$(n obs)"
  [ $(n test) -ge 1036 ] && [ $(n rand) -ge 1190 ] && [ $(n obs) -ge 1190 ] || exit 1
  touch data/.collected
fi
[ -f data/models.joblib ] || docker run --rm -v "$V" cnt-analysis python3 train.py || exit 1
if [ ! -f data/.lived ]; then
  live; python clean.py live; live
  echo "live=$(n live)"; [ $(n live) -ge 1332 ] || exit 1
  touch data/.lived
fi
docker run --rm -v "$V" cnt-analysis python3 analyze.py > results_analysis.log 2>&1 || { tail -20 results_analysis.log; exit 1; }
docker run --rm -v "$V" cnt-analysis python3 extra.py > results_extra.log 2>&1 || { tail -20 results_extra.log; exit 1; }
echo PIPELINE_DONE
