#!/bin/sh
# usage: run_worker.sh WORKER NWORKERS
for spec in "test 150" "rand 1200" "obs 1200"; do
  set -- $spec $WN
  python3 collect.py $1 $W $NW $2
  ip -all netns delete 2>/dev/null
  sleep 2
done
