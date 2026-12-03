#!/bin/bash
cd "$(dirname "$0")"; export MSYS_NO_PATHCONV=1; V="$(pwd -W 2>/dev/null || pwd):/w"
rm -f calib/*.jsonl
for w in 0 1 2 3; do docker rm -f cal$w >/dev/null 2>&1; docker run -d --name cal$w --privileged -v "$V" cnt-testbed python3 calib.py $w 4 48 >/dev/null; done
timeout 450 docker wait cal0 cal1 cal2 cal3 >/dev/null
for w in 0 1 2 3; do docker logs cal$w 2>&1 | tail -2; docker rm -f cal$w >/dev/null; done
timeout 100 docker run --rm -v "$V" cnt-analysis python3 calib_report.py
